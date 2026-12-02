import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { buildSmoothSvgPath, easePower3Out, prefersReducedMotion, slidePill } from '../../utils/motion';

/**
 * Attaches the liquid drop-stretch active indicator to any tab bar or segmented
 * control. Automatically snaps on first mount, recalculates on resize, and
 * honors prefers-reduced-motion.
 */
export function useLiquidPill(activeKey, { radius = 8 } = {}) {
    const containerRef = useRef(null);
    const pillRef = useRef(null);
    const itemsRef = useRef(new Map());
    const mountedRef = useRef(false);

    const registerItem = useCallback((key) => (node) => {
        if (node) {
            itemsRef.current.set(key, node);
        } else {
            itemsRef.current.delete(key);
        }
    }, []);

    useLayoutEffect(() => {
        const pillEl = pillRef.current;
        const containerEl = containerRef.current;
        const targetEl = itemsRef.current.get(activeKey);
        if (!pillEl || !containerEl || !targetEl) return;
        slidePill(pillEl, targetEl, containerEl, {
            radius,
            immediate: !mountedRef.current,
        });
        mountedRef.current = true;
    }, [activeKey, radius]);

    useEffect(() => {
        const containerEl = containerRef.current;
        if (!containerEl || typeof ResizeObserver === 'undefined') return undefined;
        const ro = new ResizeObserver(() => {
            const pillEl = pillRef.current;
            const targetEl = itemsRef.current.get(activeKey);
            if (pillEl && targetEl && containerEl) {
                slidePill(pillEl, targetEl, containerEl, { radius, immediate: true });
            }
        });
        ro.observe(containerEl);
        return () => ro.disconnect();
    }, [activeKey, radius]);

    useEffect(() => {
        const pillEl = pillRef.current;
        return () => {
            if (pillEl?._bcsPillRaf && typeof cancelAnimationFrame === 'function') {
                cancelAnimationFrame(pillEl._bcsPillRaf);
                pillEl._bcsPillRaf = null;
            }
        };
    }, []);

    return { containerRef, pillRef, registerItem };
}

/**
 * Smoothly rolls a numeric KPI from its previous value to the target value.
 */
export function AnimatedNumber({ value, prefix = '', suffix = '', decimals = 0, durationMs = 620 }) {
    const numeric = Number(value);
    const valid = Number.isFinite(numeric);
    const [display, setDisplay] = useState(valid ? numeric : 0);
    const prevRef = useRef(0);

    useEffect(() => {
        if (!valid) return undefined;
        if (prefersReducedMotion() || typeof requestAnimationFrame !== 'function') {
            prevRef.current = numeric;
            setDisplay(numeric);
            return undefined;
        }
        const from = prevRef.current;
        const to = numeric;
        if (from === to) {
            setDisplay(to);
            return undefined;
        }
        let rafId = null;
        const t0 = typeof performance !== 'undefined' ? performance.now() : Date.now();
        const tick = (now) => {
            const progress = Math.min(1, Math.max(0, (now - t0) / durationMs));
            const eased = easePower3Out(progress);
            const current = from + (to - from) * eased;
            setDisplay(current);
            if (progress < 1) {
                rafId = requestAnimationFrame(tick);
            } else {
                prevRef.current = to;
                setDisplay(to);
            }
        };
        rafId = requestAnimationFrame(tick);
        return () => {
            if (rafId) cancelAnimationFrame(rafId);
        };
    }, [numeric, valid, durationMs]);

    if (!valid) return <span>—</span>;
    const formatted = decimals > 0 ? display.toFixed(decimals) : Math.round(display).toLocaleString();
    return <span>{prefix}{formatted}{suffix}</span>;
}

/**
 * Segmented vertical-capsule progress gauge inspired by executive telemetry pace cards.
 */
export function SegmentedPaceGauge({
    kicker = 'CURRICULUM PACE',
    title = 'Clinical Mastery Pace',
    percent = 0,
    caption = '',
    segments = 24,
}) {
    const clamped = Math.max(0, Math.min(100, Number(percent) || 0));
    const filledCount = Math.round((clamped / 100) * segments);

    return (
        <div className="pace-gauge-card">
            <div className="pace-gauge-head">
                <div>
                    <small className="pace-gauge-kicker">{kicker}</small>
                    <div className="pace-gauge-title">{title}</div>
                </div>
                <div className="pace-gauge-value">
                    <AnimatedNumber value={clamped} decimals={clamped % 1 === 0 ? 0 : 1} suffix="%" />
                </div>
            </div>
            <div
                className="pace-gauge-bars"
                role="progressbar"
                aria-valuenow={Math.round(clamped)}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label={`${title}: ${Math.round(clamped)}%`}
            >
                {Array.from({ length: segments }).map((_, idx) => {
                    const isFilled = idx < filledCount;
                    return (
                        <span
                            key={idx}
                            className={`pace-seg ${isFilled ? 'filled' : ''}`}
                            style={{ '--seg-delay': `${Math.min(idx * 22, 460)}ms` }}
                        />
                    );
                })}
            </div>
            {caption && <div className="pace-gauge-caption">{caption}</div>}
        </div>
    );
}

/**
 * Interactive curved SVG area chart with diagonal hatch fill and hover pin
 * showing real longitudinal clinical encounter scores.
 */
export function LongitudinalTrendChart({
    points = [],
    title = 'Clinical Score Trajectory',
    subtitle = 'Chronological performance across completed encounters',
    emptyMessage = 'Complete 2 or more scored practice or OSCE encounters to chart your longitudinal performance curve.',
}) {
    const patternId = useId().replace(/:/g, '');
    const [activeIdx, setActiveIdx] = useState(Math.max(0, points.length - 1));

    useEffect(() => {
        setActiveIdx(Math.max(0, points.length - 1));
    }, [points.length]);

    const width = 520;
    const height = 196;
    const padL = 34;
    const padR = 18;
    const padT = 22;
    const padB = 28;
    const chartW = width - padL - padR;
    const chartH = height - padT - padB;
    const baselineY = padT + chartH;

    const mapped = points.map((pt, idx) => {
        const x = points.length === 1
            ? padL + chartW / 2
            : padL + (idx / (points.length - 1)) * chartW;
        const val = Math.max(0, Math.min(100, Number(pt.score) || 0));
        const y = padT + chartH - (val / 100) * chartH;
        return { ...pt, x, y, val };
    });

    const { linePath, areaPath } = buildSmoothSvgPath(mapped, baselineY);
    const activePoint = mapped[Math.min(activeIdx, Math.max(0, mapped.length - 1))] || null;

    const latestScore = mapped.length > 0 ? mapped[mapped.length - 1].val : null;
    const delta = mapped.length >= 2 ? Math.round(mapped[mapped.length - 1].val - mapped[0].val) : null;

    return (
        <div className="trend-chart-card">
            <div className="trend-chart-head">
                <div>
                    <small className="pace-gauge-kicker">LONGITUDINAL TRAJECTORY</small>
                    <h3>{title}</h3>
                    <p>{subtitle}</p>
                </div>
                {latestScore !== null && (
                    <div className="trend-chart-metric">
                        <div className="trend-chart-big">
                            <AnimatedNumber value={latestScore} suffix="%" />
                        </div>
                        {delta !== null && (
                            <span className={`trend-delta-pill ${delta >= 0 ? 'up' : 'down'}`}>
                                {delta >= 0 ? `+${delta}%` : `${delta}%`} vs first
                            </span>
                        )}
                    </div>
                )}
            </div>

            {mapped.length === 0 ? (
                <div className="empty-state">{emptyMessage}</div>
            ) : (
                <>
                    <div className="trend-svg-wrap">
                        <svg viewBox={`0 0 ${width} ${height}`} className="trend-svg" role="img" aria-label={title}>
                            <defs>
                                <pattern id={`hatch-${patternId}`} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                                    <line x1="0" y1="0" x2="0" y2="7" className="trend-hatch-line" />
                                </pattern>
                                <linearGradient id={`fade-${patternId}`} x1="0" y1="0" x2="0" y2="1">
                                    <stop offset="0%" stopColor="var(--color-teal)" stopOpacity="0.24" />
                                    <stop offset="100%" stopColor="var(--color-teal)" stopOpacity="0.02" />
                                </linearGradient>
                            </defs>

                            {[0, 25, 50, 75, 100].map((tick) => {
                                const y = padT + chartH - (tick / 100) * chartH;
                                return (
                                    <g key={tick}>
                                        <line x1={padL} y1={y} x2={width - padR} y2={y} className="trend-grid-line" />
                                        <text x={padL - 7} y={y + 3} textAnchor="end" className="trend-axis-text">{tick}</text>
                                    </g>
                                );
                            })}

                            {areaPath && (
                                <>
                                    <path d={areaPath} fill={`url(#fade-${patternId})`} />
                                    <path d={areaPath} fill={`url(#hatch-${patternId})`} opacity="0.6" />
                                </>
                            )}

                            {linePath && (
                                <path d={linePath} className="trend-curve-path" />
                            )}

                            {activePoint && (
                                <line
                                    x1={activePoint.x}
                                    y1={padT}
                                    x2={activePoint.x}
                                    y2={baselineY}
                                    className="trend-cursor-line"
                                />
                            )}

                            {mapped.map((pt, idx) => {
                                const isActive = idx === activeIdx;
                                return (
                                    <g
                                        key={pt.key || idx}
                                        className="trend-point-group"
                                        tabIndex={0}
                                        role="button"
                                        aria-label={`${pt.label}: ${pt.val}%`}
                                        onMouseEnter={() => setActiveIdx(idx)}
                                        onFocus={() => setActiveIdx(idx)}
                                        onClick={() => setActiveIdx(idx)}
                                    >
                                        <circle cx={pt.x} cy={pt.y} r="14" fill="transparent" />
                                        <circle
                                            cx={pt.x}
                                            cy={pt.y}
                                            r={isActive ? 5.5 : 3.8}
                                            className={`trend-point-dot ${isActive ? 'active' : ''}`}
                                        />
                                        <text x={pt.x} y={height - 8} textAnchor="middle" className="trend-axis-text">
                                            {pt.shortLabel}
                                        </text>
                                    </g>
                                );
                            })}
                        </svg>
                    </div>

                    {activePoint && (
                        <div className="trend-active-tooltip" aria-live="polite">
                            <span className="trend-tooltip-dot" aria-hidden="true" />
                            <b>{activePoint.label}</b>
                            <span className="trend-tooltip-meta">{activePoint.meta}</span>
                            <strong className="trend-tooltip-score">{activePoint.val}%</strong>
                        </div>
                    )}
                </>
            )}
        </div>
    );
}
