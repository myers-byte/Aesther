// Optional CO-RE tracepoint example: observe process exec metadata only.
// Build/load with a libbpf CO-RE toolchain; never auto-load from the agent.
#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_core_read.h>

struct exec_event {
    __u32 pid;
    __u32 tgid;
    char comm[16];
};

struct {
    __uint(type, BPF_MAP_TYPE_RINGBUF);
    __uint(max_entries, 1 << 20);
} events SEC(".maps");

SEC("tracepoint/sched/sched_process_exec")
int observe_exec(void *ctx)
{
    struct exec_event *event;
    __u64 id = bpf_get_current_pid_tgid();
    event = bpf_ringbuf_reserve(&events, sizeof(*event), 0);
    if (!event)
        return 0;
    event->pid = (__u32)id;
    event->tgid = (__u32)(id >> 32);
    bpf_get_current_comm(&event->comm, sizeof(event->comm));
    bpf_ringbuf_submit(event, 0);
    return 0;
}

char LICENSE[] SEC("license") = "GPL";
