import test from 'node:test';
import assert from 'node:assert/strict';
import { ApiError, apiRequest, apiRequestWithMeta, setAuthInvalidHandler } from './api.js';

function makeSessionStorage(initial = {}) {
    const store = new Map(Object.entries(initial));
    return {
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
        removeItem: (k) => store.delete(k),
    };
}

function jsonResponse(status, body) {
    const raw = JSON.stringify(body);
    return {
        ok: status >= 200 && status < 300,
        status,
        headers: { get: (k) => (k.toLowerCase() === 'content-type' ? 'application/json' : null) },
        text: async () => raw,
        json: async () => body,
    };
}

test('apiRequest attaches bearer and session tokens and parses JSON response', async () => {
    const prevFetch = globalThis.fetch;
    const prevStorage = globalThis.sessionStorage;
    let capturedHeaders = null;

    globalThis.sessionStorage = makeSessionStorage({
        bcsAccessToken: 'tok-abc',
        bcsSessionToken: 'sess-xyz',
    });
    globalThis.fetch = async (url, init) => {
        capturedHeaders = init.headers;
        assert.equal(url, '/api/cases');
        return jsonResponse(200, { cases: [{ id: 'respiratory-severe-001' }] });
    };

    try {
        const res = await apiRequest('/cases');
        assert.equal(res.cases.length, 1);
        assert.equal(capturedHeaders.Authorization, 'Bearer tok-abc');
        assert.equal(capturedHeaders['X-Session-Token'], 'sess-xyz');
    } finally {
        globalThis.fetch = prevFetch;
        globalThis.sessionStorage = prevStorage;
    }
});

test('apiRequest retries idempotent GET once on 503 and succeeds', async () => {
    const prevFetch = globalThis.fetch;
    const prevStorage = globalThis.sessionStorage;
    let attempts = 0;

    globalThis.sessionStorage = makeSessionStorage();
    globalThis.fetch = async () => {
        attempts += 1;
        if (attempts === 1) return jsonResponse(503, { detail: 'Starting up' });
        return jsonResponse(200, { status: 'ok' });
    };

    try {
        const res = await apiRequest('/health', { retryDelayMs: 10 });
        assert.equal(res.status, 'ok');
        assert.equal(attempts, 2);
    } finally {
        globalThis.fetch = prevFetch;
        globalThis.sessionStorage = prevStorage;
    }
});

test('apiRequest NEVER auto-retries non-idempotent POST/PATCH/DELETE on 503 or network error', async () => {
    const prevFetch = globalThis.fetch;
    const prevStorage = globalThis.sessionStorage;
    globalThis.sessionStorage = makeSessionStorage();

    try {
        for (const method of ['POST', 'PATCH', 'DELETE']) {
            let attempts = 0;
            globalThis.fetch = async () => {
                attempts += 1;
                return jsonResponse(503, { detail: 'Temporary overload' });
            };
            await assert.rejects(
                () => apiRequest('/sessions', { method, body: JSON.stringify({ case_id: 'malaria-001' }), retries: 3, retryDelayMs: 5 }),
                (err) => err instanceof ApiError && err.status === 503 && err.code === 'BACKEND_UNAVAILABLE' && err.retryable === false
            );
            assert.equal(attempts, 1, `${method} must never auto-retry`);
        }
    } finally {
        globalThis.fetch = prevFetch;
        globalThis.sessionStorage = prevStorage;
    }
});

test('apiRequest normalizes 401/403 without retrying and notifies auth handler on 401', async () => {
    const prevFetch = globalThis.fetch;
    const prevStorage = globalThis.sessionStorage;
    let attempts = 0;
    let notified = 0;

    globalThis.sessionStorage = makeSessionStorage({ bcsAccessToken: 'expired-token' });
    setAuthInvalidHandler(() => { notified += 1; });
    globalThis.fetch = async () => {
        attempts += 1;
        return jsonResponse(401, { detail: 'Session expired. Please sign in again.' });
    };

    try {
        await assert.rejects(
            () => apiRequest('/auth/me', { retries: 2, retryDelayMs: 5 }),
            (err) => err instanceof ApiError && err.status === 401 && err.code === 'UNAUTHORIZED' && err.retryable === false
        );
        assert.equal(attempts, 1);
        assert.equal(notified, 1);
    } finally {
        setAuthInvalidHandler(null);
        globalThis.fetch = prevFetch;
        globalThis.sessionStorage = prevStorage;
    }
});

test('apiRequest enforces timeout via AbortController and surfaces TIMEOUT error', async () => {
    const prevFetch = globalThis.fetch;
    const prevStorage = globalThis.sessionStorage;
    globalThis.sessionStorage = makeSessionStorage();

    globalThis.fetch = async (_url, init) => new Promise((_resolve, reject) => {
        init.signal.addEventListener('abort', () => {
            const abortErr = new Error('Aborted');
            abortErr.name = 'AbortError';
            reject(abortErr);
        });
    });

    try {
        await assert.rejects(
            () => apiRequest('/cases', { timeoutMs: 25, retries: 0 }),
            (err) => err instanceof ApiError && err.code === 'TIMEOUT' && err.retryable === true
        );
    } finally {
        globalThis.fetch = prevFetch;
        globalThis.sessionStorage = prevStorage;
    }
});

test('apiRequest respects external AbortSignal cancellation immediately without retry', async () => {
    const prevFetch = globalThis.fetch;
    const prevStorage = globalThis.sessionStorage;
    let attempts = 0;
    globalThis.sessionStorage = makeSessionStorage();

    const controller = new AbortController();
    globalThis.fetch = async (_url, init) => new Promise((_resolve, reject) => {
        attempts += 1;
        init.signal.addEventListener('abort', () => {
            const abortErr = new Error('Aborted');
            abortErr.name = 'AbortError';
            reject(abortErr);
        });
    });

    setTimeout(() => controller.abort(), 15);

    try {
        await assert.rejects(
            () => apiRequest('/cases', { signal: controller.signal, retries: 2, timeoutMs: 5000 }),
            (err) => err instanceof ApiError && err.code === 'ABORTED' && err.retryable === false
        );
        assert.equal(attempts, 1);
    } finally {
        globalThis.fetch = prevFetch;
        globalThis.sessionStorage = prevStorage;
    }
});

test('apiRequestWithMeta preserves 202 status for pending institutional approval registration', async () => {
    const prevFetch = globalThis.fetch;
    const prevStorage = globalThis.sessionStorage;
    globalThis.sessionStorage = makeSessionStorage();

    globalThis.fetch = async () => jsonResponse(202, {
        authenticated: false,
        approval_required: true,
        access_token: null,
        message: 'Awaiting administrator approval.',
    });

    try {
        const res = await apiRequestWithMeta('/auth/register', {
            method: 'POST',
            body: JSON.stringify({ email: 'student@ur.ac.rw' }),
            skipAuth: true,
        });
        assert.equal(res.status, 202);
        assert.equal(res.data.approval_required, true);
        assert.equal(res.data.access_token, null);
    } finally {
        globalThis.fetch = prevFetch;
        globalThis.sessionStorage = prevStorage;
    }
});
