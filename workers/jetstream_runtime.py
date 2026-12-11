"""Shared at-least-once JetStream worker delivery and dead-letter policy."""
import json

MAX_DELIVERIES = 5
ACK_WAIT_SECONDS = 30
MAX_RETRY_DELAY_SECONDS = 30
MAX_DEAD_LETTER_BYTES = 16 * 1024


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
    if len(encoded.encode("utf-8")) > MAX_DEAD_LETTER_BYTES:
        encoded = encoded[:MAX_DEAD_LETTER_BYTES]
    return {
        "worker": worker,
        "task": encoded,
        "error": str(error)[:512],
        "deliveries": int(deliveries),
        "status": "dead_lettered",
    }


async def ensure_stream(js, name, subjects):
    try:
        await js.stream_info(name)
    except Exception:
        try:
            await js.add_stream(name=name, subjects=subjects)
        except Exception:
            await js.stream_info(name)


async def durable_pull_subscribe(js, subject, durable):
    from nats.js.api import AckPolicy, ConsumerConfig

    config = ConsumerConfig(
        durable_name=durable,
        ack_policy=AckPolicy.EXPLICIT,
        ack_wait=ACK_WAIT_SECONDS,
        max_deliver=MAX_DELIVERIES,
        filter_subject=subject,
    )
    return await js.pull_subscribe(subject, durable=durable, config=config)


async def process_message(msg, js, handler, worker, result_subject, dead_subject):
    """Ack only after durable result publication; retry transient failures."""
    try:
        deliveries = int(msg.metadata.num_delivered)
    except Exception:
        deliveries = 1

    task = None
    try:
        task = json.loads(msg.data)
        result = handler(task)
    except Exception as error:
        terminal = is_permanent_error(error) or deliveries >= MAX_DELIVERIES
        if not terminal:
            try:
                await msg.nak(delay=retry_delay(deliveries))
            except Exception:
                pass
            return "retry"
        result = {
            "id": task.get("id") if isinstance(task, dict) else None,
            "status": "failed",
            "error": str(error)[:512],
        }
        envelope = dead_letter_envelope(worker, task, error, deliveries)
        try:
            await js.publish(dead_subject, json.dumps(envelope, sort_keys=True).encode())
            await js.publish(result_subject, json.dumps(result, sort_keys=True).encode())
            await msg.ack()
            return "dead_lettered"
        except Exception:
            try:
                await msg.nak(delay=retry_delay(deliveries))
            except Exception:
                pass
            return "publish_retry"

    try:
        await js.publish(result_subject, json.dumps(result, sort_keys=True).encode())
        await msg.ack()
        return "completed"
    except Exception:
        try:
            await msg.nak(delay=retry_delay(deliveries))
        except Exception:
            pass
        return "publish_retry"
