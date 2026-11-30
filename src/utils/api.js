export const API = '/api';
export const DEFAULT_TIMEOUT_MS = 15_000;

const IDEMPOTENT_METHODS = new Set(['GET', 'HEAD']);
const RETRYABLE_STATUSES = new Set([502, 503, 504]);

let authInvalidHandler = null;

/**
 * Register an optional callback invoked when an authenticated request receives HTTP 401.
 * Callers remain responsible for deciding whether to clear browser storage.
 */
export function setAuthInvalidHandler(handler) {
    authInvalidHandler = typeof handler === 'function' ? handler : null;
}

export class ApiError extends Error {
    constructor(message, { status = 0, code = 'HTTP_ERROR', retryable = false, detail = null } = {}) {
        super(message);
        this.name = 'ApiError';
        this.status = status;
        this.code = code;
        this.retryable = Boolean(retryable);
        this.detail = detail ?? message;
    }
}

function getStorageItem(key) {
    try {
        return typeof sessionStorage !== 'undefined' ? (sessionStorage.getItem(key) || '') : '';
    } catch {
        return '';
    }
}

function composeSignal(externalSignal, timeoutMs) {
    const controller = new AbortController();
    let timedOut = false;

    const onExternalAbort = () => {
        controller.abort(externalSignal?.reason);
    };

    if (externalSignal) {
        if (externalSignal.aborted) {
            controller.abort(externalSignal.reason);
        } else {
            externalSignal.addEventListener('abort', onExternalAbort, { once: true });
        }
    }

    const timer = timeoutMs > 0
        ? setTimeout(() => {
            timedOut = true;
            controller.abort(new Error('Request timed out'));
        }, timeoutMs)
        : null;

    const cleanup = () => {
        if (timer) clearTimeout(timer);
        if (externalSignal) {
            externalSignal.removeEventListener('abort', onExternalAbort);
        }
    };

    return {
        signal: controller.signal,
        isTimedOut: () => timedOut,
        isExternalAborted: () => Boolean(externalSignal?.aborted),
        cleanup,
    };
}

function delay(ms, signal) {
    return new Promise((resolve, reject) => {
        if (signal?.aborted) {
            reject(new ApiError('Request cancelled.', { status: 0, code: 'ABORTED', retryable: false }));
            return;
        }
        const timer = setTimeout(() => {
            if (signal) signal.removeEventListener('abort', onAbort);
            resolve();
        }, ms);
        const onAbort = () => {
            clearTimeout(timer);
            reject(new ApiError('Request cancelled.', { status: 0, code: 'ABORTED', retryable: false }));
        };
        if (signal) signal.addEventListener('abort', onAbort, { once: true });
    });
}

async function parseErrorDetail(response, fallback) {
    try {
        const text = await response.text();
        if (!text) return fallback;
        const payload = JSON.parse(text);
        if (typeof payload?.detail === 'string' && payload.detail.trim()) {
            return payload.detail.trim();
        }
        if (Array.isArray(payload?.detail) && payload.detail.length) {
            const first = payload.detail[0];
            if (first?.msg) return String(first.msg);
        }
        if (typeof payload?.message === 'string' && payload.message.trim()) {
            return payload.message.trim();
        }
    } catch {
        // Ignore non-JSON error payloads
    }
    return fallback;
}

/**
 * Perform an HTTP request against the Bestie Clinical Sim API and return { status, ok, data }.
 *
 * Guarantees:
 * - Bounded request timeout via AbortController (default 15s) composed with caller signal.
 * - Consistent ApiError normalization (UNAUTHORIZED, FORBIDDEN, TIMEOUT, ABORTED, NETWORK_ERROR, BACKEND_UNAVAILABLE, HTTP_ERROR).
 * - Safe retry policy: ONLY idempotent GET/HEAD requests retry transient network or 502/503/504 failures.
 *   Non-idempotent mutations (POST/PUT/PATCH/DELETE) NEVER auto-retry.
 */
export async function apiRequestWithMeta(path, opts = {}) {
    const {
        timeoutMs = DEFAULT_TIMEOUT_MS,
        retries,
        retryDelayMs = 350,
        skipAuth = false,
        signal: externalSignal,
        headers: customHeaders = {},
        ...fetchOpts
    } = opts;

    const method = String(fetchOpts.method || 'GET').toUpperCase();
    const isIdempotent = IDEMPOTENT_METHODS.has(method);
    const maxRetries = isIdempotent ? Math.max(0, Number.isInteger(retries) ? retries : 1) : 0;

    const st = skipAuth ? '' : getStorageItem('bcsSessionToken');
    const access = skipAuth ? '' : getStorageItem('bcsAccessToken');

    const headers = {
        ...(fetchOpts.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...(access ? { Authorization: `Bearer ${access}` } : {}),
        ...(st ? { 'X-Session-Token': st } : {}),
        ...customHeaders,
    };

    const url = path.startsWith('http://') || path.startsWith('https://') || path.startsWith(API + '/')
        ? path
        : API + path;

    let attempt = 0;
    while (true) {
        const composed = composeSignal(externalSignal, timeoutMs);
        try {
            const response = await fetch(url, {
                ...fetchOpts,
                method,
                headers,
                signal: composed.signal,
            });
            composed.cleanup();

            if (!response.ok) {
                const defaultMsg = response.status >= 500
                    ? `Service temporarily unavailable (${response.status}). Please try again shortly.`
                    : `Request failed (${response.status}).`;
                const detail = await parseErrorDetail(response, defaultMsg);

                if (response.status === 401) {
                    const err = new ApiError(detail, {
                        status: 401,
                        code: 'UNAUTHORIZED',
                        retryable: false,
                        detail,
                    });
                    if (!skipAuth && access && authInvalidHandler) {
                        try { authInvalidHandler(err); } catch { /* ignore listener errors */ }
                    }
                    throw err;
                }

                if (response.status === 403) {
                    throw new ApiError(detail, {
                        status: 403,
                        code: 'FORBIDDEN',
                        retryable: false,
                        detail,
                    });
                }

                const isBackendUnavailable = RETRYABLE_STATUSES.has(response.status);
                if (isBackendUnavailable && attempt < maxRetries) {
                    attempt += 1;
                    await delay(retryDelayMs * attempt, externalSignal);
                    continue;
                }

                throw new ApiError(detail, {
                    status: response.status,
                    code: isBackendUnavailable ? 'BACKEND_UNAVAILABLE' : 'HTTP_ERROR',
                    retryable: isIdempotent && isBackendUnavailable,
                    detail,
                });
            }

            let data = null;
            if (response.status !== 204) {
                const contentType = response.headers?.get?.('content-type') || '';
                if (!contentType || contentType.includes('application/json')) {
                    const text = await response.text();
                    data = text ? JSON.parse(text) : null;
                } else {
                    data = await response.text();
                }
            }

            return { status: response.status, ok: true, data };
        } catch (err) {
            composed.cleanup();
            if (err instanceof ApiError) {
                throw err;
            }
            if (composed.isExternalAborted()) {
                throw new ApiError('Request cancelled.', {
                    status: 0,
                    code: 'ABORTED',
                    retryable: false,
                });
            }
            if (composed.isTimedOut() || err?.name === 'AbortError') {
                if (attempt < maxRetries) {
                    attempt += 1;
                    await delay(retryDelayMs * attempt, externalSignal);
                    continue;
                }
                throw new ApiError(
                    'The request timed out while contacting the server. Please check your connection and try again.',
                    { status: 0, code: 'TIMEOUT', retryable: isIdempotent }
                );
            }
            if (attempt < maxRetries) {
                attempt += 1;
                await delay(retryDelayMs * attempt, externalSignal);
                continue;
            }
            throw new ApiError(
                'Unable to reach the server. Please check your network connection and try again.',
                { status: 0, code: 'NETWORK_ERROR', retryable: isIdempotent }
            );
        }
    }
}

export async function apiRequest(path, opts = {}) {
    const { data } = await apiRequestWithMeta(path, opts);
    return data;
}

export async function downloadAuthenticatedCsv(path, filename, opts = {}) {
    const access = getStorageItem('bcsAccessToken');
    const composed = composeSignal(opts.signal, opts.timeoutMs ?? 30_000);
    try {
        const res = await fetch(API + path, {
            headers: access ? { Authorization: `Bearer ${access}` } : {},
            signal: composed.signal,
        });
        composed.cleanup();
        if (!res.ok) {
            const detail = await parseErrorDetail(res, `Export failed (${res.status}).`);
            throw new ApiError(detail, {
                status: res.status,
                code: res.status === 401 ? 'UNAUTHORIZED' : res.status === 403 ? 'FORBIDDEN' : 'HTTP_ERROR',
                retryable: false,
                detail,
            });
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
    } catch (err) {
        composed.cleanup();
        if (err instanceof ApiError) throw err;
        if (composed.isTimedOut() || err?.name === 'AbortError') {
            throw new ApiError('CSV export timed out. Please try again.', { status: 0, code: 'TIMEOUT', retryable: true });
        }
        throw new ApiError('Unable to download export due to a network error.', { status: 0, code: 'NETWORK_ERROR', retryable: true });
    }
}
