/**
 * Zero-dependency clinical dashboard motion utilities.
 *
 * Implements liquid drop-stretch active pill transitions (leading edge faster,
 * trailing edge following via CSS clip-path: inset(...)), smooth cubic-bezier
 * numeric roll-ups, and smooth SVG spline geometry, while automatically
 * honoring `prefers-reduced-motion: reduce`.
 */

export function clamp01(t) {
    if (t <= 0) return 0;
    if (t >= 1) return 1;
    return t;
}

export function easePower3Out(t) {
    const u = 1 - clamp01(t);
    return 1 - u * u * u;
}

export function easePower3InOut(t) {
    const x = clamp01(t);
    return x < 0.5
        ? 4 * x * x * x
        : 1 - Math.pow(-2 * x + 2, 3) / 2;
}

export function prefersReducedMotion() {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
        return false;
    }
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function computeInsetRect(containerRect, targetRect) {
    return {
        t: Math.max(0, targetRect.top - containerRect.top),
        r: Math.max(0, containerRect.right - targetRect.right),
        b: Math.max(0, containerRect.bottom - targetRect.bottom),
        l: Math.max(0, targetRect.left - containerRect.left),
    };
}

export function formatClipInset(inset, radiusPx = 10) {
    return `inset(${inset.t.toFixed(2)}px ${inset.r.toFixed(2)}px ${inset.b.toFixed(2)}px ${inset.l.toFixed(2)}px round ${radiusPx}px)`;
}

export function resolveLiquidAxes(from, to) {
    const vertical = Math.abs(to.t - from.t) > Math.abs(to.l - from.l);
    if (vertical) {
        return {
            vertical: true,
            lead: to.t > from.t ? 'b' : 't',
            trail: to.t > from.t ? 't' : 'b',
            cross: ['l', 'r'],
        };
    }
    return {
        vertical: false,
        lead: to.l > from.l ? 'r' : 'l',
        trail: to.l > from.l ? 'l' : 'r',
        cross: ['t', 'b'],
    };
}

/**
 * Animates an overlay pill element smoothly into `targetEl` inside `containerEl`
 * with leading/trailing edge stretch physics (`clip-path: inset(...)`).
 */
export function slidePill(pillEl, targetEl, containerEl, options = {}) {
    if (!pillEl || !targetEl || !containerEl) return;
    const {
        radius = 10,
        leadMs = 340,
        trailMs = 550,
        immediate = false,
    } = options;

    if (pillEl._bcsPillRaf && typeof cancelAnimationFrame === 'function') {
        cancelAnimationFrame(pillEl._bcsPillRaf);
        pillEl._bcsPillRaf = null;
    }

    const to = computeInsetRect(
        containerEl.getBoundingClientRect(),
        targetEl.getBoundingClientRect()
    );
    const prev = pillEl._bcsPillState;

    if (!prev || immediate || prefersReducedMotion() || typeof requestAnimationFrame !== 'function') {
        pillEl._bcsPillState = { ...to };
        pillEl.style.clipPath = formatClipInset(to, radius);
        pillEl.style.opacity = '1';
        return;
    }

    const start = { ...prev };
    const { lead, trail, cross } = resolveLiquidAxes(start, to);
    const maxDuration = Math.max(leadMs, trailMs);
    const t0 = typeof performance !== 'undefined' ? performance.now() : Date.now();

    const step = (now) => {
        const elapsed = Math.max(0, now - t0);
        const pLead = easePower3Out(elapsed / leadMs);
        const pTrail = easePower3InOut(elapsed / trailMs);
        const pCross = easePower3Out(elapsed / leadMs);

        const curr = { ...start };
        curr[lead] = start[lead] + (to[lead] - start[lead]) * pLead;
        curr[trail] = start[trail] + (to[trail] - start[trail]) * pTrail;
        cross.forEach((axis) => {
            curr[axis] = start[axis] + (to[axis] - start[axis]) * pCross;
        });

        pillEl._bcsPillState = curr;
        pillEl.style.clipPath = formatClipInset(curr, radius);
        pillEl.style.opacity = '1';

        if (elapsed < maxDuration) {
            pillEl._bcsPillRaf = requestAnimationFrame(step);
        } else {
            pillEl._bcsPillState = { ...to };
            pillEl.style.clipPath = formatClipInset(to, radius);
            pillEl._bcsPillRaf = null;
        }
    };

    pillEl._bcsPillRaf = requestAnimationFrame(step);
}

export function getTimeOfDayGreeting(date = new Date()) {
    const hr = date.getHours();
    if (hr < 12) return 'Good morning';
    if (hr < 17) return 'Good afternoon';
    return 'Good evening';
}

/**
 * Generates a smooth monotone-like cubic SVG curve and closed area polygon
 * from an array of `{ x, y }` coordinates.
 */
export function buildSmoothSvgPath(points, baselineY) {
    if (!Array.isArray(points) || points.length === 0) {
        return { linePath: '', areaPath: '' };
    }
    if (points.length === 1) {
        const p = points[0];
        const linePath = `M ${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
        return { linePath, areaPath: '' };
    }

    let d = `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;
    for (let i = 0; i < points.length - 1; i += 1) {
        const p0 = points[i];
        const p1 = points[i + 1];
        const midX = (p0.x + p1.x) / 2;
        d += ` C ${midX.toFixed(1)} ${p0.y.toFixed(1)}, ${midX.toFixed(1)} ${p1.y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
    }

    const first = points[0];
    const last = points[points.length - 1];
    const areaPath = `${d} L ${last.x.toFixed(1)} ${baselineY.toFixed(1)} L ${first.x.toFixed(1)} ${baselineY.toFixed(1)} Z`;
    return { linePath: d, areaPath };
}
