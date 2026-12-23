// JSON transport shared by the customer-facing APIs. Each API keeps its own error type.
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public param: string | null = null,
  ) {
    super(message);
  }
}

export interface Failure {
  status: number;
  code: string;
  message: string;
  param: string | null;
  retryAfter: number | null;
  attemptsRemaining: number | null;
}

const defaultError = ({ status, code, message, param }: Failure) =>
  new ApiError(status, code, message, param);

/** How long a request may take before the page stops waiting: a read or a poll is asked
 *  again soon, so it gives up sooner than a step that pays or verifies. */
export const READ_TIMEOUT_MS = 10_000;
export const WRITE_TIMEOUT_MS = 30_000;

export type RequestOptions = RequestInit & { timeoutMs?: number };

const NETWORK_FAILURE = {
  status: 0, code: "network_error",
  message: "We couldn't reach SecurePay. Check your connection and try again.",
  param: null, retryAfter: null, attemptsRemaining: null,
} as const;

const aborted = (e: unknown) => {
  const name = (e as { name?: unknown } | null)?.name;
  return name === "AbortError" || name === "TimeoutError";
};

function timeoutSignal(ms: number): AbortSignal | undefined {
  return typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
    ? AbortSignal.timeout(ms) : undefined;
}

export function jsonClient(base: string, makeError: (failure: Failure) => ApiError = defaultError) {
  return async function call<T>(path: string, options?: RequestOptions): Promise<T> {
    const { timeoutMs, ...init } = options ?? {};
    const method = (init.method ?? "GET").toUpperCase();
    // A request that times out ends like a lost connection (status 0), so a pay step that
    // timed out shows "it may still go through", never "try again".
    const signal = init.signal ?? timeoutSignal(timeoutMs ?? (method === "GET" ? READ_TIMEOUT_MS : WRITE_TIMEOUT_MS));
    let response: Response;
    try {
      response = await fetch(`${base}/${path}`, {
        ...init,
        headers: { Accept: "application/json", "Content-Type": "application/json" },
        credentials: "same-origin",
        cache: "no-store",
        ...(signal ? { signal } : {}),
      });
    } catch {
      throw makeError({ ...NETWORK_FAILURE });
    }
    if (response.status === 204) return undefined as T;
    const body = await response.json().catch((e: unknown) => {
      // Cut off while the reply was arriving: the answer is unknown, as with no reply at all.
      if (aborted(e)) throw makeError({ ...NETWORK_FAILURE });
      return null;
    });
    if (!response.ok) {
      const err = body?.error;
      const retry = Number(response.headers.get("Retry-After"));
      throw makeError({
        status: response.status,
        code: err?.code ?? "unknown_error",
        message: err?.message ?? "Something went wrong.",
        param: err?.param ?? null,
        retryAfter: Number.isFinite(retry) && retry > 0 ? retry : null,
        attemptsRemaining: typeof body?.attempts_remaining === "number" ? body.attempts_remaining : null,
      });
    }
    return body as T;
  };
}
