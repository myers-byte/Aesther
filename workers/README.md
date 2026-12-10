# Worker plane
The local SQLite queue and safe task worker are a development baseline. NATS JetStream, cgroups v2, cpuset/NUMA placement, real-time scheduling and GPU worker pools are not yet integrated. Never grant SCHED_FIFO or device access to untrusted jobs.
