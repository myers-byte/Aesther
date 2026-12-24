/** Client for the AETHER control plane API. Uses only what Node 22 and browsers already have. */

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
type Body = { [key: string]: Json };
export interface Guest {
  id: string;
  status: string;
  memory_mib?: number;
  cpus?: number;
}

export class Aether {
  private readonly url: string;
  private readonly token: string;

  constructor(token = "", url = "http://127.0.0.1:8787") {
    this.token = token;
    this.url = url.replace(/\/+$/, "");
  }

  async request<T = Json>(method: "GET" | "POST", path: string, body?: Body): Promise<T> {
    const headers: Record<string, string> = this.token ? { Authorization: `Bearer ${this.token}` } : {};
    if (method === "POST") headers["Content-Type"] = "application/json";
    const answer = await fetch(this.url + path, {
      method,
      headers,
      body: method === "POST" ? JSON.stringify(body ?? {}) : undefined,
    });
    const data = await answer.json().catch(() => ({}));
    if (!answer.ok) throw new ApiError(answer.status, data?.error ?? `HTTP ${answer.status}`);
    return data as T;
  }

  async guests(): Promise<Guest[]> {
    return (await this.request<{ instances: Guest[] }>("GET", "/api/vms")).instances;
  }

  guest<T = Json>(id: string, action: string, options: Body = {}): Promise<T> {
    return this.request<T>("POST", `/api/vms/${encodeURIComponent(id)}/${encodeURIComponent(action)}`, options);
  }

  /** Submit a job, wait for it and return its result. */
  async runJob<T = Json>(kind: string, payload: Body = {}, timeoutMs = 3_600_000): Promise<T> {
    const { id } = await this.request<{ id: string }>("POST", "/api/jobs", { kind, payload });
    const limit = Date.now() + timeoutMs;
    while (Date.now() < limit) {
      const job = await this.request<{ status: string; result: T; error?: string }>("GET", `/api/jobs/${id}`);
      if (job.status === "completed") return job.result;
      if (job.status === "failed" || job.status === "cancelled") {
        throw new ApiError(409, job.error ?? `the job was ${job.status}`);
      }
      await new Promise((done) => setTimeout(done, 500));
    }
    throw new Error(`job ${id} did not finish in time`);
  }
}
