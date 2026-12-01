#!/usr/bin/env python3
"""Append frozen repository chunks to a fresh 1M ACO chat and run checkpoint suites."""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any


HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_MAP = HERE / "repo-map.json"
PROMPTS = [
    "write a python function that merges two sorted lists into one sorted list, with docstring.",
    "explain the difference between mmap and read for loading large files, one paragraph.",
    "write a bash script that watches a directory and prints new files as they appear.",
]
REASONING_MODES = ("off",)
LOGICAL_CONTEXT = 1_048_576
QUESTION_TRIALS = 3
QUESTION_MAX_TOKENS = 400
WARMUP_MAX_TOKENS = 40
FILL_MAX_TOKENS = 32
FINAL_SUITE_RESERVE = 22_000
EXPECTED_HOT_PAGES = 256


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def common_prefix_length(left: list[int], right: list[int]) -> int:
    limit = min(len(left), len(right))
    index = 0
    while index < limit and left[index] == right[index]:
        index += 1
    return index


def key_from(path: pathlib.Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            return line.strip().split()[0]
    raise RuntimeError(f"API key file has no usable key: {path}")


def request(base: str, path: str, body: dict[str, Any] | None, key: str,
            timeout: float = 180.0) -> tuple[int, bytes]:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers,
                                 method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def object_request(base: str, path: str, body: dict[str, Any] | None, key: str,
                   timeout: float = 180.0) -> dict[str, Any]:
    status, raw = request(base, path, body, key, timeout)
    if status != 200:
        raise RuntimeError(f"{path} returned HTTP {status}: {raw[:500].decode(errors='replace')}")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise RuntimeError(f"{path} returned a non-object")
    return value


def load_map(path: pathlib.Path) -> tuple[dict[str, Any], bytes, list[dict[str, Any]]]:
    raw_map = path.read_bytes()
    manifest = json.loads(raw_map)
    if manifest.get("protocol") != "repo-fixed-token-chunks-v1":
        raise RuntimeError("unsupported frozen repository map protocol")
    if int(manifest.get("chunk_tokens", 0)) != 16_384 or len(manifest.get("chunks", [])) != 64:
        raise RuntimeError("expected the frozen 64 x 16,384-token source map")
    payload = pathlib.Path(manifest["payload_root"])
    chunks: list[dict[str, Any]] = []
    cursor = 0
    for meta in manifest["chunks"]:
        chunk = (payload / meta["file"]).read_bytes()
        if digest(chunk) != meta["sha256"]:
            raise RuntimeError(f"frozen chunk hash mismatch: {meta['file']}")
        if int(meta["corpus_start_byte"]) != cursor or int(meta["corpus_end_byte"]) != cursor + len(chunk):
            raise RuntimeError(f"non-contiguous frozen chunk: {meta['file']}")
        chunk.decode("utf-8")
        chunks.append({"meta": meta, "text": chunk.decode("utf-8"), "raw": chunk})
        cursor += len(chunk)
    corpus = (payload / manifest["corpus_file"]).read_bytes()
    if digest(corpus) != manifest["corpus_sha256"] or cursor != len(corpus):
        raise RuntimeError("frozen corpus digest or chunk coverage mismatch")
    if int(manifest["mapped_content_tokens"]) != 1_048_576:
        raise RuntimeError("frozen map does not contain 1,048,576 mapped source tokens")
    return manifest, raw_map, chunks


def prompt_body(model: str, messages: list[dict[str, Any]], max_tokens: int,
                *, stream: bool, reasoning_effort: str) -> dict[str, Any]:
    request_effort = "none" if reasoning_effort == "off" else reasoning_effort
    thinking_enabled = reasoning_effort != "off"
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0,
        "seed": 42,
        "reasoning_effort": request_effort,
        "ignore_eos": False,
        "stream": stream,
        "cache_prompt": True,
        "chat_template_kwargs": {
            "reasoning_effort": request_effort,
            "enable_thinking": thinking_enabled,
            "preserve_thinking": thinking_enabled,
        },
    }
    if stream:
        body["stream_options"] = {"include_usage": True}
    return body


def exact_prompt_tokens(base: str, model: str, messages: list[dict[str, Any]], key: str,
                        reasoning_effort: str = "off", max_tokens: int = QUESTION_MAX_TOKENS) -> int:
    return len(exact_prompt_token_ids(base, model, messages, key, reasoning_effort, max_tokens))


def exact_prompt_token_ids(base: str, model: str, messages: list[dict[str, Any]], key: str,
                           reasoning_effort: str = "off",
                           max_tokens: int = QUESTION_MAX_TOKENS) -> list[int]:
    sizing_body = prompt_body(model, messages, max_tokens, stream=False,
                              reasoning_effort=reasoning_effort)
    rendered = object_request(base, "/apply-template", sizing_body, key)["prompt"]
    if not isinstance(rendered, str):
        raise RuntimeError("/apply-template returned no rendered prompt")
    tokenized = object_request(base, "/tokenize", {
        "content": rendered, "add_special": True, "parse_special": True,
    }, key)
    tokens = tokenized.get("tokens")
    if not isinstance(tokens, list) or any(not isinstance(token, int) for token in tokens):
        raise RuntimeError("/tokenize returned no authoritative token IDs")
    return tokens


def slot_snapshot(base: str, key: str) -> Any:
    status, raw = request(base, "/slots", None, key, timeout=20.0)
    if status != 200:
        return {"http_status": status, "body": raw[:1000].decode(errors="replace")}
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"http_status": status, "body": raw[:1000].decode(errors="replace")}


def verify_live_server(run_dir: pathlib.Path, expected_pages: int) -> None:
    log_path = run_dir / "server.log"
    pid_path = run_dir / "server.pid"
    if not log_path.is_file() or not pid_path.is_file():
        raise RuntimeError("launcher did not leave server.log and server.pid for preflight verification")
    log = log_path.read_text(encoding="utf-8", errors="replace")
    required = {
        "1M admitted pager geometry":
            rf"KV pager startup: .*context_tokens=1048576 .*admitted_pages={expected_pages} .*mtp_rows=1048576 .*admission_accepted=1",
        "1M target context": r"llama_context: n_ctx\s+=\s+1048576",
        "4x YaRN frequency scale": r"llama_context: freq_scale\s+=\s+0\.25",
        "full-L GPU MTP reservation": r"MTP KV reservation committed: rows=1048576 .*backend=gpu",
    }
    for label, pattern in required.items():
        if re.search(pattern, log) is None:
            raise RuntimeError(f"server preflight could not confirm {label}; see {log_path}")
    server_pid = int(pid_path.read_text(encoding="utf-8").strip())
    raw_pids = subprocess.check_output(
        ["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader"],
        text=True, timeout=15)
    compute_pids = {int(line.strip()) for line in raw_pids.splitlines() if line.strip().isdigit()}
    if compute_pids != {server_pid}:
        raise RuntimeError(f"CUDA process isolation failed: expected only launcher PID {server_pid}, "
                           f"found {sorted(compute_pids)}")


def parse_sse(raw_lines: list[bytes]) -> tuple[
        str, str, dict[str, Any], dict[str, Any], str | None, dict[str, Any] | None]:
    content: list[str] = []
    reasoning: list[str] = []
    usage: dict[str, Any] = {}
    timings: dict[str, Any] = {}
    finish_reason = None
    stream_error = None
    for line in raw_lines:
        if not line.startswith(b"data:"):
            continue
        payload = line[5:].strip()
        if payload == b"[DONE]":
            continue
        try:
            item = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("error"), dict):
            stream_error = item["error"]
        if isinstance(item.get("usage"), dict):
            usage = item["usage"]
        if isinstance(item.get("timings"), dict):
            timings = item["timings"]
        choices = item.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else {}
        if isinstance(choice, dict):
            finish_reason = choice.get("finish_reason") or finish_reason
            delta = choice.get("delta", {})
            if isinstance(delta, dict):
                text = delta.get("content")
                think = delta.get("reasoning_content", delta.get("reasoning"))
                if isinstance(text, str):
                    content.append(text)
                if isinstance(think, str):
                    reasoning.append(think)
    return "".join(content), "".join(reasoning), usage, timings, finish_reason, stream_error


def call_stream(base: str, model: str, messages: list[dict[str, Any]], max_tokens: int,
                key: str, raw_path: pathlib.Path, reasoning_effort: str) -> dict[str, Any]:
    body = prompt_body(model, messages, max_tokens, stream=True,
                       reasoning_effort=reasoning_effort)
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base.rstrip("/") + "/v1/chat/completions", data=payload,
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"}, method="POST")
    start = time.monotonic()
    first_delta = None
    raw_lines: list[bytes] = []
    status = None
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    with raw_path.open("wb") as raw_file:
        with urllib.request.urlopen(req, timeout=3600) as response:
            status = response.status
            for line in response:
                elapsed = time.monotonic() - start
                raw_file.write(line)
                raw_lines.append(line)
                if first_delta is None and line.startswith(b"data:"):
                    try:
                        event = json.loads(line[5:].strip())
                        choices = event.get("choices", []) if isinstance(event, dict) else []
                        delta = choices[0].get("delta", {}) if choices else {}
                        if isinstance(delta, dict) and (
                                delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning")):
                            first_delta = elapsed
                    except (json.JSONDecodeError, AttributeError, IndexError, TypeError):
                        pass
            raw_file.flush()
    content, reasoning, usage, timings, finish_reason, stream_error = parse_sse(raw_lines)
    return {
        "http_status": status,
        "wall_seconds": time.monotonic() - start,
        "ttft_wall_seconds": first_delta,
        "content": content,
        "reasoning_content": reasoning,
        "usage": usage,
        "timings": timings,
        "finish_reason": finish_reason,
        "stream_error": stream_error,
        "request_sha256": digest(payload),
        "raw_sha256": digest(raw_path.read_bytes()),
        "raw_bytes": raw_path.stat().st_size,
    }


def write_record(path: pathlib.Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        out.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:18080")
    parser.add_argument("--api-key-file", type=pathlib.Path, default=pathlib.Path("/srv/ai/config/llama/api-keys"))
    parser.add_argument("--map", type=pathlib.Path, default=DEFAULT_MAP)
    parser.add_argument("--model", default="qwen38-aco-iq3s-yarn1m")
    parser.add_argument("--output", type=pathlib.Path, default=HERE / "curve-client")
    parser.add_argument("--series", choices=("p2-256k", "full"), default="p2-256k",
                        help="p2-256k reproduces the 262,144-token Prompt 2 suite; full runs all checkpoints")
    parser.add_argument("--server-evidence-dir", type=pathlib.Path, default=None,
                        help="directory containing the matched server.log and server.pid")
    parser.add_argument("output_dir", nargs="?", type=pathlib.Path,
                        help="optional positional output directory for the benchmark launcher")
    args = parser.parse_args()
    if args.output_dir is not None:
        args.output = args.output_dir

    key = key_from(args.api_key_file)
    manifest, raw_map, chunks = load_map(args.map)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "raw").mkdir(exist_ok=True)
    records_path = args.output / "records.jsonl"
    if records_path.exists() or any((args.output / "raw").iterdir()):
        raise RuntimeError(f"refusing non-fresh output directory: {records_path} already exists")

    base = args.endpoint.rstrip("/")
    verify_live_server(args.server_evidence_dir or args.output.parent, expected_pages=EXPECTED_HOT_PAGES)
    initial_slots = slot_snapshot(base, key)
    if isinstance(initial_slots, list) and any(
            int(slot.get("n_prompt_tokens", 0) or 0) > 0 for slot in initial_slots if isinstance(slot, dict)):
        raise RuntimeError("server slot is not empty; refusing to replay prior history as a fresh conversation")

    # Leave the 22K suite reserve plus one max-size fill reply at the last
    # fill boundary; the measured occupancy includes the acknowledgement.
    targets = ((262_144,) if args.series == "p2-256k" else
               (262_144, 524_288, 786_432, LOGICAL_CONTEXT - FINAL_SUITE_RESERVE - FILL_MAX_TOKENS))
    measured_prompts = PROMPTS[:2] if args.series == "p2-256k" else PROMPTS
    system = (
        "You are a coding assistant. Read the repository excerpts as context. "
        "For each source append, reply with one concise acknowledgment, at most 12 words. "
        "Answer each benchmark question directly and concisely."
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    config = {
        "endpoint": base, "model": args.model, "series": args.series, "logical_context": LOGICAL_CONTEXT,
        "hot_pages": EXPECTED_HOT_PAGES,
        "sampling": {"temperature": 0, "seed": 42, "reasoning_efforts": ["off"], "ignore_eos": False},
        "fill_max_tokens": FILL_MAX_TOKENS, "question_max_tokens": QUESTION_MAX_TOKENS,
        "warmup_max_tokens": WARMUP_MAX_TOKENS,
        "question_trials_per_prompt": QUESTION_TRIALS,
        "prompts": measured_prompts, "reasoning_modes": list(REASONING_MODES),
        "targets": list(targets), "map_sha256": digest(raw_map),
        "corpus_sha256": manifest["corpus_sha256"],
        "initial_slots": initial_slots,
        "cache_policy": "ordinary prefix cache with rendered token prefix checks; no slot erase/save/restore calls",
    }
    (args.output / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    chunk_index = 0
    source_cursor = 0
    source_tokens_appended = 0
    source_append_requests = 0
    target_index = 0
    checkpoint_results: list[dict[str, Any]] = []

    def preflight(label: str, proposed_messages: list[dict[str, Any]], max_tokens: int,
                  reasoning_effort: str = "off") -> tuple[int, list[int]]:
        token_ids = exact_prompt_token_ids(base, args.model, proposed_messages, key,
                                           reasoning_effort, max_tokens)
        count = len(token_ids)
        if count + max_tokens > LOGICAL_CONTEXT:
            raise RuntimeError(f"{label} needs {count} prompt + {max_tokens} output tokens; context is {LOGICAL_CONTEXT}")
        return count, token_ids

    last_prompt_ids: list[int] | None = None

    while target_index < len(targets) and chunk_index < len(chunks):
        target = targets[target_index]
        occupancy = exact_prompt_tokens(base, args.model, messages, key)
        if occupancy >= target:
            checkpoint: dict[str, Any] = {
                "target": target,
                "authoritative_prompt_tokens_before_suite": occupancy,
                "source_mapped_tokens_appended": source_tokens_appended,
                "source_chunks_appended": chunk_index,
                "suite": [],
            }
            # Warm prompt 1 once, then measure every exact prompt three times.
            # Every Q/A remains in this same history with thinking disabled.
            for effort in REASONING_MODES:
                for phase, prompt_index, repetition, max_tokens in (
                    [("warmup", 0, 1, WARMUP_MAX_TOKENS)] +
                    [("measured", pi, trial, QUESTION_MAX_TOKENS)
                     for pi in range(len(measured_prompts)) for trial in range(1, QUESTION_TRIALS + 1)]
                ):
                    question = measured_prompts[prompt_index]
                    user = {"role": "user", "content": question}
                    proposed = messages + [user]
                    prompt_tokens, benchmark_prompt_ids = preflight(
                        f"target {target} {effort} {phase} P{prompt_index + 1} rep {repetition}",
                        proposed, max_tokens, effort)
                    if last_prompt_ids is None:
                        raise RuntimeError("missing prior local prompt tokens for prefix-safety check")
                    prefix_tokens = common_prefix_length(last_prompt_ids, benchmark_prompt_ids)
                    minimum_prefix = max(0, len(last_prompt_ids) - 1024)
                    prefix_matches = prefix_tokens >= minimum_prefix
                    if not prefix_matches:
                        write_record(records_path, {
                            "kind": "benchmark_refused", "checkpoint_target": target,
                            "phase": phase, "reasoning_effort": effort,
                            "prompt_id": f"P{prompt_index + 1}", "repetition": repetition,
                            "preflight_prompt_tokens": prompt_tokens,
                            "prior_prompt_token_count": len(last_prompt_ids),
                            "prior_prompt_token_sha256": digest(json.dumps(last_prompt_ids).encode()),
                            "common_prefix_tokens": prefix_tokens,
                            "minimum_prefix_tokens_required": minimum_prefix,
                            "local_prefix_matches": False,
                            "reason": "rendered/tokenized common prefix below threshold; request not sent",
                        })
                        raise RuntimeError("rendered prompt common prefix below threshold; benchmark was not sent")
                    before_slots = slot_snapshot(base, key)
                    raw_path = args.output / "raw" / (
                        f"L{target}-{effort}-{phase}-P{prompt_index + 1}-{repetition}.sse")
                    answer = call_stream(base, args.model, proposed, max_tokens, key, raw_path, effort)
                    usage = answer["usage"]
                    prompt_count = usage.get("prompt_tokens")
                    cached_value = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
                    cached = cached_value if isinstance(cached_value, int) else None
                    minimum_cached = max(0, len(last_prompt_ids) - 1024)
                    record = {
                        "kind": "benchmark", "checkpoint_target": target,
                        "checkpoint_occupancy_before_suite": occupancy,
                        "phase": phase, "reasoning_effort": effort,
                        "prompt_id": f"P{prompt_index + 1}", "prompt": question,
                        "repetition": repetition, "preflight_prompt_tokens": prompt_tokens,
                        "actual_prompt_tokens": prompt_count, "cached_tokens": cached,
                        "new_prompt_tokens": prompt_count - cached if isinstance(prompt_count, int) else None,
                        "max_output_tokens": max_tokens,
                        "output_tokens": usage.get("completion_tokens"),
                        "backend_timings": answer["timings"],
                        "wall_seconds": answer["wall_seconds"],
                        "ttft_wall_seconds": answer["ttft_wall_seconds"],
                        "finish_reason": answer["finish_reason"],
                        "stream_error": answer["stream_error"],
                        "prior_prompt_token_count": len(last_prompt_ids),
                        "prior_prompt_token_sha256": digest(json.dumps(last_prompt_ids).encode()),
                        "common_prefix_tokens": prefix_tokens,
                        "minimum_prefix_tokens_required": minimum_prefix,
                        "local_prefix_matches": prefix_matches,
                        "minimum_cached_tokens_required": minimum_cached,
                        "content": answer["content"], "reasoning_content": answer["reasoning_content"],
                        "before_slots": before_slots,
                        "request_sha256": answer["request_sha256"], "raw_path": str(raw_path),
                        "raw_sha256": answer["raw_sha256"], "raw_bytes": answer["raw_bytes"],
                    }
                    if answer["stream_error"] or answer["http_status"] != 200:
                        record["status"] = "failed"
                        write_record(records_path, record)
                        print(json.dumps({"event": "benchmark_error", "L": target,
                                          "phase": phase, "reasoning_effort": effort,
                                          "http_status": answer["http_status"],
                                          "stream_error": answer["stream_error"],
                                          "raw_path": str(raw_path)}), flush=True)
                        raise RuntimeError(f"benchmark server error: {answer['stream_error'] or answer['http_status']}")
                    record["cache_prefix_reused"] = cached is not None and cached >= minimum_cached
                    if not record["cache_prefix_reused"]:
                        record["status"] = "failed_cache_prefix_miss"
                        write_record(records_path, record)
                        print(json.dumps({"event": "cache_prefix_miss", "L": target,
                                          "expected_prior_prompt_tokens": len(last_prompt_ids),
                                          "cached_tokens": cached,
                                          "minimum_cached_tokens": minimum_cached,
                                          "raw_path": str(raw_path)}), flush=True)
                        raise RuntimeError("material prefix-cache miss; stopped before continuing")
                    assistant: dict[str, Any] = {"role": "assistant", "content": answer["content"]}
                    if answer["reasoning_content"]:
                        assistant["reasoning_content"] = answer["reasoning_content"]
                    messages.extend([user, assistant])
                    after_slots = slot_snapshot(base, key)
                    record["after_slots"] = after_slots
                    last_prompt_ids = benchmark_prompt_ids
                    write_record(records_path, record)
                    checkpoint["suite"].append({
                        "phase": phase, "reasoning_effort": effort,
                        "prompt_id": f"P{prompt_index + 1}", "repetition": repetition,
                        "preflight_prompt_tokens": prompt_tokens,
                        "actual_prompt_tokens": prompt_count, "cached_tokens": cached,
                        "output_tokens": usage.get("completion_tokens"),
                        "backend_timings": answer["timings"],
                        "wall_seconds": answer["wall_seconds"],
                        "ttft_wall_seconds": answer["ttft_wall_seconds"],
                        "finish_reason": answer["finish_reason"],
                    })
                    print(json.dumps({"event": "benchmark", "L": target,
                                      "phase": phase, "reasoning_effort": effort,
                                      "prompt_id": f"P{prompt_index + 1}", "repetition": repetition,
                                      "prompt_tokens": prompt_count, "cached_tokens": cached,
                                      "output_tokens": usage.get("completion_tokens"),
                                      "backend_timings": answer["timings"],
                                      "wall_seconds": answer["wall_seconds"],
                                      "ttft_wall_seconds": answer["ttft_wall_seconds"]}), flush=True)
            checkpoint["authoritative_prompt_tokens_after_suite"] = exact_prompt_tokens(
                base, args.model, messages, key)
            checkpoint_results.append(checkpoint)
            target_index += 1
            continue

        chunk = chunks[chunk_index]
        chunk_meta = chunk["meta"]
        # This user span contains only the next disjoint frozen chunk. Old source
        # stays in ordinary conversation history and is never repeated in the span.
        chunk_begin = int(chunk_meta["corpus_start_byte"])
        chunk_end = int(chunk_meta["corpus_end_byte"])
        if source_cursor < chunk_begin or source_cursor >= chunk_end:
            raise RuntimeError("source cursor does not point at the next disjoint map range")
        remaining_raw = chunk["raw"][source_cursor - chunk_begin:]
        remaining_text = remaining_raw.decode("utf-8")
        user_text = f"Repository source append {chunk_index:02d}/64:\n{remaining_text}\n\nAcknowledge briefly."
        user = {"role": "user", "content": user_text}
        proposed = messages + [user]
        prompt_tokens = exact_prompt_tokens(base, args.model, proposed, key, "off", FILL_MAX_TOKENS)
        selected_text = remaining_text
        selected_raw = remaining_raw
        if prompt_tokens + FILL_MAX_TOKENS + FINAL_SUITE_RESERVE > LOGICAL_CONTEXT:
            # Fit a UTF-8 prefix of this next disjoint map range, leaving room
            # for the 1M checkpoint and all three measured generations.
            low, high, best = 0, len(remaining_text), 0
            while low <= high:
                mid = (low + high) // 2
                candidate_text = remaining_text[:mid]
                candidate = messages + [{"role": "user", "content":
                    f"Repository source append {chunk_index:02d}/64:\n{candidate_text}\n\nAcknowledge briefly."}]
                count = exact_prompt_tokens(base, args.model, candidate, key, "off", FILL_MAX_TOKENS)
                if count + FILL_MAX_TOKENS + FINAL_SUITE_RESERVE <= LOGICAL_CONTEXT:
                    best = mid
                    low = mid + 1
                else:
                    high = mid - 1
            if best == 0:
                print(json.dumps({"event": "fill_stop", "reason": "reserved_context_headroom",
                                  "next_chunk": chunk_index, "prompt_tokens_if_appended": prompt_tokens,
                                  "required_headroom": FILL_MAX_TOKENS + FINAL_SUITE_RESERVE,
                                  "source_cursor_byte": source_cursor}), flush=True)
                break
            selected_text = remaining_text[:best]
            selected_raw = selected_text.encode("utf-8")
            user = {"role": "user", "content":
                f"Repository source append {chunk_index:02d}/64:\n{selected_text}\n\nAcknowledge briefly."}
            proposed = messages + [user]
            prompt_tokens = exact_prompt_tokens(base, args.model, proposed, key, "off", FILL_MAX_TOKENS)
            if prompt_tokens + FILL_MAX_TOKENS + FINAL_SUITE_RESERVE > LOGICAL_CONTEXT:
                raise RuntimeError("prefix-fit search returned an unsafe prompt")
        before_slots = slot_snapshot(base, key)
        raw_path = args.output / "raw" / f"fill-{source_append_requests:02d}-chunk-{chunk_index:02d}.sse"
        prompt_ids = exact_prompt_token_ids(base, args.model, proposed, key, "off", FILL_MAX_TOKENS)
        if len(prompt_ids) != prompt_tokens:
            raise RuntimeError("fill prompt token count changed between preflight and prefix capture")
        answer = call_stream(base, args.model, proposed, FILL_MAX_TOKENS, key, raw_path, "off")
        if answer["stream_error"] or answer["http_status"] != 200:
            tokenized_source = object_request(base, "/tokenize", {
                "content": selected_text, "add_special": False, "parse_special": True,
            }, key).get("tokens")
            write_record(records_path, {
                "kind": "source_append", "status": "failed",
                "append_index": chunk_index, "map_chunk_id": chunk_meta["id"],
                "map_chunk_file": chunk_meta["file"],
                "source_cursor_byte_begin": source_cursor,
                "source_cursor_byte_end": source_cursor + len(selected_raw),
                "source_sha256": digest(selected_raw),
                "source_content_tokens": len(tokenized_source) if isinstance(tokenized_source, list) else None,
                "prompt_preflight_tokens": prompt_tokens,
                "http_status": answer["http_status"], "stream_error": answer["stream_error"],
                "raw_path": str(raw_path), "raw_sha256": answer["raw_sha256"],
                "raw_bytes": answer["raw_bytes"],
            })
            raise RuntimeError(f"fill server error: {answer['stream_error'] or answer['http_status']}; see {raw_path}")
        assistant = {"role": "assistant", "content": answer["content"]}
        if answer["reasoning_content"]:
            assistant["reasoning_content"] = answer["reasoning_content"]
        messages.extend([user, assistant])
        after_slots = slot_snapshot(base, key)
        record = {
            "kind": "source_append", "append_index": chunk_index,
            "map_chunk_id": chunk_meta["id"], "map_chunk_file": chunk_meta["file"],
            "map_chunk_tokens": chunk_meta["content_tokens"],
            "source_cursor_byte_begin": source_cursor,
            "source_cursor_byte_end": source_cursor + len(selected_raw),
            "source_sha256": digest(selected_raw),
            "source_partial_chunk": len(selected_raw) != len(remaining_raw),
            "prompt_preflight_tokens": prompt_tokens,
            "actual_prompt_tokens": answer["usage"].get("prompt_tokens"),
            "cached_tokens": (answer["usage"].get("prompt_tokens_details") or {}).get("cached_tokens"),
            "new_prompt_tokens": answer["usage"].get("prompt_tokens") -
                (answer["usage"].get("prompt_tokens_details") or {}).get("cached_tokens", 0)
                if isinstance(answer["usage"].get("prompt_tokens"), int) else None,
            "output_tokens": answer["usage"].get("completion_tokens"),
            "backend_timings": answer["timings"], "wall_seconds": answer["wall_seconds"],
            "ttft_wall_seconds": answer["ttft_wall_seconds"], "content": answer["content"],
            "reasoning_content": answer["reasoning_content"], "before_slots": before_slots,
            "after_slots": after_slots, "request_sha256": answer["request_sha256"],
            "raw_path": str(raw_path), "raw_sha256": answer["raw_sha256"],
            "raw_bytes": answer["raw_bytes"],
        }
        tokenized_source = object_request(base, "/tokenize", {
            "content": selected_text, "add_special": False, "parse_special": True,
        }, key).get("tokens")
        if not isinstance(tokenized_source, list) or any(not isinstance(token, int) for token in tokenized_source):
            raise RuntimeError("/tokenize returned no IDs for the appended repository span")
        source_tokens_appended += len(tokenized_source)
        record["source_content_tokens"] = len(tokenized_source)
        last_prompt_ids = prompt_ids
        write_record(records_path, record)
        source_append_requests += 1
        source_cursor += len(selected_raw)
        if source_cursor == chunk_end:
            chunk_index += 1
        print(json.dumps({"event": "fill", "append": chunk_index, "of": len(chunks),
                          "mapped_tokens": source_tokens_appended,
                          "prompt_tokens": record["actual_prompt_tokens"],
                          "cached_tokens": record["cached_tokens"],
                          "new_prompt_tokens": record["new_prompt_tokens"],
                          "brief_reply": answer["content"][:180],
                          "backend_timings": answer["timings"],
                          "wall_seconds": answer["wall_seconds"],
                          "ttft_wall_seconds": answer["ttft_wall_seconds"]}), flush=True)

    # Run any reached checkpoints only. If the 1M checkpoint was not reached,
    # retain a terminal occupancy receipt instead of resending map content.
    final_occupancy = exact_prompt_tokens(base, args.model, messages, key)
    complete = target_index == len(targets)
    result_label = "p2_256k_retest_complete" if args.series == "p2-256k" else "complete"
    summary = {
        "result": result_label if complete else "incomplete_headroom_or_map_exhausted",
        "targets_reached": [row["target"] for row in checkpoint_results],
        "checkpoint_occupancies": checkpoint_results,
        "final_authoritative_prompt_tokens": final_occupancy,
        "remaining_context_tokens": LOGICAL_CONTEXT - final_occupancy,
        "source_chunks_appended": chunk_index,
        "source_append_requests": source_append_requests,
        "source_mapped_tokens_appended": source_tokens_appended,
        "source_cursor_byte": source_cursor,
        "map_sha256": digest(raw_map), "initial_slots": initial_slots,
        "note": "One continuous in-memory conversation; ordinary server prefix caching; no slot reset or state restore.",
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"event": "summary", **summary}), flush=True)
    return 0 if complete else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, OSError, RuntimeError, ValueError, urllib.error.URLError) as error:
        print(f"run-1m-curve-client: {error}", file=sys.stderr)
        raise SystemExit(2)
