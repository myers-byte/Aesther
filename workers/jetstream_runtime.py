"""Shared at-least-once JetStream worker delivery and dead-letter policy."""
import asyncio
import json
import os


def _max_deliveries():
    try:
        value = int(os.getenv("AETHER_MAX_DELIVERIES", "5"))
    except (TypeError, ValueError):
        value = 5
    return max(1, min(value, 10))


MAX_DELIVERIES = _max_deliveries()
ACK_WAIT_SECONDS = 30
MAX_RETRY_DELAY_SECONDS = 30
MAX_DEAD_LETTER_BYTES = 16 * 1024
MAX_MESSAGE_BYTES = 128 * 1024


def retry_delay(deliveries):
    """Exponential retry delay, capped to keep recovery bounded."""
    return min(2 ** max(0, int(deliveries) - 1), MAX_RETRY_DELAY_SECONDS)


def is_permanent_error(error):
    """Malformed or invalid task payloads should not be retried."""
    return isinstance(error, (ValueError, TypeError))


def dead_letter_envelope(worker, task, error, deliveries):
    try:
        encoded = json.dumps(task, separators=(",", ":"), sort_keys=True)
    except (TypeError, ValueError):
        encoded = repr(task)
    encoded_bytes = encoded.encode("utf-8")
    if len(encoded_bytes) > MAX_DEAD_LETTER_BYTES:
        encoded = encoded_bytes[:MAX_DEAD_LETTER_BYTES].decode("utf-8", "ignore")
    return {
        "worker": worker,
        "task": encoded,
        "error": str(error)[:512],
        "deliveries": int(deliveries),
        "status": "dead_lettered",
    }


async def ensure_stream(js, name, subjects, max_msgs=50000,
                       max_bytes=256 * 1024 * 1024, max_age=7 * 24 * 3600,
                       max_msg_size=MAX_MESSAGE_BYTES):
    try:
        info = await js.stream_info(name)
    except Exception:
        try:
            await js.add_stream(
                name=name, subjects=subjects, max_msgs=max_msgs,
                max_bytes=max_bytes, max_age=max_age, max_msg_size=max_msg_size,
            )
        except Exception:
            await js.stream_info(name)
        return

    config = info.config
    updates = {}
    current_subjects = set(config.subjects or [])
    if not set(subjects).issubset(current_subjects):
        updates["subjects"] = sorted(current_subjects.union(subjects))
    if config.max_msgs is None or config.max_msgs <= 0 or config.max_msgs > max_msgs:
        updates["max_msgs"] = max_msgs
    if config.max_bytes is None or config.max_bytes <= 0 or config.max_bytes > max_bytes:
        updates["max_bytes"] = max_bytes
    if config.max_age is None or config.max_age <= 0 or config.max_age > max_age:
        updates["max_age"] = max_age
    if config.max_msg_size is None or config.max_msg_size <= 0 or config.max_msg_size > max_msg_size:
        updates["max_msg_size"] = max_msg_size
    if updates:
        for key, value in updates.items():
            setattr(config, key, value)
        await js.update_stream(config=config)


async def durable_pull_subscribe(js, subject, durable):
    from nats.js.api import AckPolicy, ConsumerConfig

    config = ConsumerConfig(
        durable_name=durable,
        ack_policy=AckPolicy.EXPLICIT,
        ack_wait=ACK_WAIT_SECONDS,
        # Keep server redelivery unlimited so a worker crash on the final
        # application attempt still reaches the worker's dead-letter path.
        max_deliver=-1,
        filter_subject=subject,
        max_ack_pending=1,
    )
    return await js.pull_subscribe(subject, durable=durable, config=config)


async def run_with_heartbeat(msg, handler, task):
    """Run inference off-loop and extend the JetStream ack deadline while it runs."""
    loop = asyncio.get_running_loop()
    future = loop.run_in_executor(None, handler, task)
    interval = max(0.05, ACK_WAIT_SECONDS / 3)
    while True:
        try:
            return await asyncio.wait_for(asyncio.shield(future), timeout=interval)
        except asyncio.TimeoutError:
            try:
                await msg.in_progress()
            except Exception:
                # Keep the computation alive; a failed heartbeat is followed
                # by normal result publication/ack or redelivery on disconnect.
                continue


async def publish_dead_letter(msg, js, worker, task, error, deliveries,
                             result_subject, dead_subject):
    failure = {
        "id": task.get("id") if isinstance(task, dict) else None,
        "status": "failed",
        "error": str(error)[:512],
    }
    envelope = dead_letter_envelope(worker, task, error, deliveries)
    try:
        await js.publish(dead_subject, json.dumps(envelope, sort_keys=True).encode())
        await js.publish(result_subject, json.dumps(failure, sort_keys=True).encode())
        await msg.ack()
        return "dead_lettered"
    except Exception:
        try:
            await msg.nak(delay=retry_delay(deliveries))
        except Exception:
            pass
        return "publish_retry"


async def process_message(msg, js, handler, worker, result_subject, dead_subject, approval_subject=None):
    """Ack only after durable result publication; retry transient failures."""
    try:
        deliveries = int(msg.metadata.num_delivered)
    except Exception:
        deliveries = 1

    task = None
    try:
        if len(msg.data) > MAX_MESSAGE_BYTES:
            raise ValueError("task message exceeds worker size limit")
        task = json.loads(msg.data)
    except Exception as error:
        if task is None:
            task = {"raw": msg.data[:MAX_DEAD_LETTER_BYTES].decode("utf-8", "replace")}
        return await publish_dead_letter(
            msg, js, worker, task, error, deliveries, result_subject, dead_subject
        )

    # A worker crash can consume a delivery without reaching the handler.
    # On the first delivery beyond the application budget, dead-letter it
    # before executing again so crashes cannot create an infinite poison loop.
    if deliveries > MAX_DELIVERIES:
        error = RuntimeError("worker delivery budget exhausted after repeated crashes")
        return await publish_dead_letter(
            msg, js, worker, task, error, deliveries, result_subject, dead_subject
        )

    try:
        result = await run_with_heartbeat(msg, handler, task)
    except Exception as error:
        if is_permanent_error(error) or deliveries >= MAX_DELIVERIES:
            return await publish_dead_letter(
                msg, js, worker, task, error, deliveries, result_subject, dead_subject
            )
        try:
            await msg.nak(delay=retry_delay(deliveries))
        except Exception:
            pass
        return "retry"

    try:
        result_payload = json.dumps(result, sort_keys=True).encode()
    except (TypeError, ValueError) as error:
        return await publish_dead_letter(
            msg, js, worker, task, error, deliveries, result_subject, dead_subject
        )
    if len(result_payload) > MAX_MESSAGE_BYTES:
        error = ValueError("worker result exceeds message size limit")
        return await publish_dead_letter(
            msg, js, worker, task, error, deliveries, result_subject, dead_subject
        )

    try:
        await js.publish(result_subject, result_payload)
        if approval_subject and isinstance(result, dict) and result.get("status") == "awaiting_human_approval":
            await js.publish(approval_subject, result_payload)
        await msg.ack()
        return "completed"
    except Exception:
        try:
            await msg.nak(delay=retry_delay(deliveries))
        except Exception:
            pass
        return "publish_retry"
