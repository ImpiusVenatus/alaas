export interface AuditEventInput {
  actor: Record<string, unknown>;
  action: string;
  resource: Record<string, unknown>;
  data?: Record<string, unknown>;
}

export type BufferPolicy = "drop-oldest" | "block-with-timeout";

export interface AuditLogClientOptions {
  endpoint: string;
  apiKey: string;
  stream?: string;
  flushIntervalMs?: number;
  batchSize?: number;
  bufferMax?: number;
  bufferPolicy?: BufferPolicy;
  blockTimeoutMs?: number;
}

interface QueuedEvent extends AuditEventInput {
  client_event_id: string;
  client_ts: string;
}

export class AuditLogClient {
  private endpoint: string;
  private apiKey: string;
  private stream: string;
  private flushIntervalMs: number;
  private batchSize: number;
  private bufferMax: number;
  private bufferPolicy: BufferPolicy;
  private blockTimeoutMs: number;
  private buffer: QueuedEvent[] = [];
  private dropped = 0;
  private timer: ReturnType<typeof setInterval> | null = null;

  constructor(opts: AuditLogClientOptions) {
    this.endpoint = opts.endpoint.replace(/\/$/, "");
    this.apiKey = opts.apiKey;
    this.stream = opts.stream ?? "default";
    this.flushIntervalMs = opts.flushIntervalMs ?? 2000;
    this.batchSize = opts.batchSize ?? 50;
    this.bufferMax = opts.bufferMax ?? 1000;
    this.bufferPolicy = opts.bufferPolicy ?? "drop-oldest";
    this.blockTimeoutMs = opts.blockTimeoutMs ?? 100;
    this.timer = setInterval(() => void this.flush(), this.flushIntervalMs);
  }

  get droppedEvents(): number {
    return this.dropped;
  }

  log(event: AuditEventInput): void {
    try {
      if (this.buffer.length >= this.bufferMax) {
        if (this.bufferPolicy === "drop-oldest") {
          this.buffer.shift();
          this.dropped++;
        } else {
          this.dropped++;
          return;
        }
      }
      this.buffer.push({
        ...event,
        client_event_id: crypto.randomUUID(),
        client_ts: new Date().toISOString(),
      });
    } catch {
      this.dropped++;
    }
  }

  async flush(): Promise<void> {
    if (this.buffer.length === 0) return;
    const batch = this.buffer.splice(0, this.batchSize);
    const payload = {
      stream: this.stream,
      ingest_id: crypto.randomUUID(),
      events: batch,
    };

    let backoff = 1000;
    for (let attempt = 0; attempt < 6; attempt++) {
      try {
        const resp = await fetch(`${this.endpoint}/v1/events:batch`, {
          method: "POST",
          headers: {
            Authorization: `Bearer ${this.apiKey}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify(payload),
        });
        if (resp.status < 500) {
          if (resp.status >= 400) this.dropped += batch.length;
          return;
        }
      } catch {
        /* retry */
      }
      await new Promise((r) => setTimeout(r, backoff + Math.random() * 500));
      backoff = Math.min(backoff * 2, 30000);
    }
    this.dropped += batch.length;
  }

  async close(): Promise<void> {
    if (this.timer) clearInterval(this.timer);
    await this.flush();
  }
}

export * from "./verify.js";
