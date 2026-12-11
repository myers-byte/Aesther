"""Shared JetStream worker delivery policy with bounded retries and a durable DLQ."""
import json

MAX_DELIVERIES = 5
MAX_RETRY_DELAY_SECONDS = 30


def retry_delay(deliveries):
    deliveries = max(1, int(deliveries))
    return min(2 ** (deliveries - 1), MAX_RETRY_DELAY_SECONDS)


async def ensure_stream(js, name, subject):
    try:
        await js.stream_info(name)
    except Exception:
        try:
            await js.add_stream(name=name, subjects=[subject])
        except Exception:
            await js.stream_info(name)


async def handle_delivery(js, message, handler, result_subject, dead_subject, namespace):
    metadata = await message.metadata()
    delivery = int(metadata.num_delivered)
    sequence = int(metadata.sequence.stream)
    task_id = "unknown"
    try:
        if len(message.data) > 131072:
            raise ValueError("message too large")
        task = json.loads(message.data)
        if isinstance(task, dict):
            task_id = str(task.get("id", ""))[:128] or "unknown"
        result = handler(task)
    except (ValueError, TypeError, json.JSONDecodeError, FileNotFoundError) as error:
        result = {"id": task_id, "status": "failed", "error": str(error)[:256]}
        await js.publish(result_subject, json.dumps(result, sort_keys=True).encode(),
                         headers={"Nats-Msg-Id": f"{namespace}-result-{task_id}-{sequence}"})
        dead = {"id": task_id, "delivery": delivery, "sequence": sequence,
                "error": str(error)[:256], "payload": message.data.decode("utf-8", errors="replace")[:131072]}
        await js.publish(dead_subject, json.dumps(dead, sort_keys=True).encode(),
                         headers={"Nats-Msg-Id": f"{namespace}-dead-{sequence}"})
        await message.ack()
        return "dead_lettered"
    except Exception as error:
        if delivery < MAX_DELIVERIES:
            await message.nak(delay=retry_delay(delivery))
            return "retry_scheduled"
        result = {"id": task_id, "status": "failed", "error": str(error)[:256]}
        await js.publish(result_subject, json.dumps(result, sort_keys=True).encode(),
                         headers={"Nats-Msg-Id": f"{namespace}-result-{task_id}-{sequence}"})
        dead = {"id": task_id, "delivery": delivery, "sequence": sequence,
                "error": str(error)[:256], "payload": message.data.decode("utf-8", errors="replace")[:131072]}
        await js.publish(dead_subject, json.dumps(dead, sort_keys=True).encode(),
                         headers={"Nats-Msg-Id": f"{namespace}-dead-{sequence}"})
        await message.ack()
        return "dead_lettered"

    await js.publish(result_subject, json.dumps(result, sort_keys=True).encode(),
                     headers={"Nats-Msg-Id": f"{namespace}-result-{task_id}-{sequence}"})
    await message.ack()
    return "completed"
