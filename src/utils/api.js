export const API = '/api';

export async function apiRequest(path, opts = {}) {
    const st = sessionStorage.getItem('bcsSessionToken') || '';
    const access = sessionStorage.getItem('bcsAccessToken') || '';
    const headers = {
        'Content-Type': 'application/json',
        ...(access ? { Authorization: `Bearer ${access}` } : {}),
        ...(st ? { 'X-Session-Token': st } : {}),
        ...(opts.headers || {}),
    };
    const r = await fetch(API + path, { ...opts, headers });
    if (!r.ok) {
        let msg = `Request failed (${r.status})`;
        try {
            const payload = await r.json();
            msg = payload.detail || msg;
        } catch {
            /* ignore non-JSON body */
        }
        const err = new Error(msg);
        err.status = r.status;
        throw err;
    }
    return r.json();
}

export async function downloadAuthenticatedCsv(path, filename) {
    const access = sessionStorage.getItem('bcsAccessToken') || '';
    const res = await fetch(API + path, {
        headers: access ? { Authorization: `Bearer ${access}` } : {},
    });
    if (!res.ok) {
        let msg = `Export failed (${res.status})`;
        try { msg = (await res.json()).detail || msg; } catch { }
        throw new Error(msg);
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
}
